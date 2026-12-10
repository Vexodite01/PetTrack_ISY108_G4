"""V5.1 features: username sign-in, Active Products / units, automatic SKUs, sale references,
purchase order document and dispatch, receiving rules, "Other" incidents, export purposes, deployment settings."""
import csv
import io
import threading
from decimal import Decimal

import pytest

from conftest import (OWNER_EMAIL, OWNER_PW, OWNER_USERNAME, STAFF_EMAIL, STAFF_PW, STAFF_USERNAME, ApiClient,
                      reconciled, stock)
from services.common import today_manila


def csv_rows(resp):
    text = resp.get_data(as_text=True).lstrip("﻿")
    return list(csv.reader(io.StringIO(text)))


# ============================================================== authentication

def test_username_and_email_both_sign_in(anon, users):
    assert anon.login(OWNER_USERNAME, OWNER_PW).status_code == 302
    other = ApiClient(anon.c.application.test_client())
    assert other.login(OWNER_EMAIL, OWNER_PW).status_code == 302            # email kept for compatibility
    third = ApiClient(anon.c.application.test_client())
    assert third.login(f"  {OWNER_USERNAME.upper()} ", OWNER_PW).status_code == 302   # trimmed, case-insensitive


def test_old_email_form_field_still_accepted(anon, users):
    assert anon.login(OWNER_EMAIL, OWNER_PW, field="email").status_code == 302


def test_wrong_credentials_rejected_with_same_message(anon, users):
    for name in (OWNER_USERNAME, "nobody", "nobody@pettrack.example"):
        r = ApiClient(anon.c.application.test_client()).login(name, "Wrong-pass-123")
        assert r.status_code in (400, 422) and "Incorrect username or password" in r.get_data(as_text=True)


def test_login_page_label_and_no_prefill(anon):
    html = anon.get("/login").get_data(as_text=True)
    assert "Username or email" in html and 'placeholder="Enter your username"' in html
    assert 'name="username"' in html and 'value=""' in html
    assert "jeolee" not in html.lower() and OWNER_EMAIL not in html


def test_throttling_cannot_be_bypassed_by_switching_username_and_email(anon, users, app):
    limit = app.config["LOGIN_MAX_FAILURES"]
    for i in range(limit):
        name = STAFF_USERNAME if i % 2 == 0 else STAFF_EMAIL                 # alternate the two names
        anon.login(name, "Wrong-pass-123")
    for name in (STAFF_USERNAME, STAFF_EMAIL):
        r = ApiClient(anon.c.application.test_client()).login(name, STAFF_PW)
        assert r.status_code == 429, name                                    # same account key -> locked


def test_duplicate_usernames_prevented(owner, admin, users):
    r = owner.post("/api/accounts", {"full_name": "Another Person", "username": STAFF_USERNAME,
                                     "email": "another@pettrack.example"})
    assert r.status_code == 422 and "username" in r.get_json()["fields"]
    from psycopg import errors
    with pytest.raises(errors.UniqueViolation):
        admin.execute("""INSERT INTO users (full_name, username, email, password_hash, role)
                         VALUES ('X', %s, 'x@pettrack.example', '!', 'Staff')""", (OWNER_USERNAME,))


def test_username_rules_enforced_by_database(admin, users):
    from psycopg import errors
    for bad in ("Ab", "UPPER", "has space", "-start"):
        with pytest.raises(errors.CheckViolation):
            admin.execute("""INSERT INTO users (full_name, username, email, password_hash, role)
                             VALUES ('X', %s, 'x1@pettrack.example', '!', 'Staff')""", (bad,))


def test_owner_sets_username_and_staff_cannot(owner, staff, users, admin):
    sid = users["staff"]["user_id"]
    assert staff.post(f"/api/accounts/{sid}/username", {"username": "hacker"}).status_code == 403
    r = owner.post(f"/api/accounts/{sid}/username", {"username": "Miguel.Staff"})
    assert r.status_code == 200
    row = admin.execute("SELECT username, password_hash FROM users WHERE user_id = %s", (sid,)).fetchone()
    assert row["username"] == "miguel.staff" and row["password_hash"] == users["staff"]["password_hash"]
    assert ApiClient(owner.c.application.test_client()).login("miguel.staff", STAFF_PW).status_code == 302
    assert owner.post(f"/api/accounts/{sid}/username", {"username": OWNER_USERNAME}).status_code == 422
    assert admin.execute("SELECT 1 FROM audit_log WHERE action = 'account.change_username'").fetchone()


def test_owner_created_staff_gets_suggested_or_chosen_username(owner, admin):
    r = owner.get("/api/accounts/suggest-username?full_name=Juan%20Dela%20Cruz")
    assert r.get_json()["data"]["username"] == "juan"
    r = owner.post("/api/accounts", {"full_name": "Juan Dela Cruz", "email": "juan@pettrack.example"})
    assert r.get_json()["data"]["user"]["username"] == "juan"
    r = owner.post("/api/accounts", {"full_name": "Juan Santos", "email": "juan.s@pettrack.example"})
    assert r.get_json()["data"]["user"]["username"] == "juan.santos"          # first name taken -> first.last
    r = owner.post("/api/accounts", {"full_name": "Ana Reyes", "username": "ana.r", "email": "ana@pettrack.example"})
    assert r.get_json()["data"]["user"]["username"] == "ana.r"


def test_request_access_requires_username(anon, admin):
    token = anon.csrf()
    r = anon.c.post("/register", data={"full_name": "No Name", "email": "noname@pettrack.example",
                                       "password": "HelperPass2026", "confirm_password": "HelperPass2026",
                                       "csrf_token": token})
    assert r.status_code == 422 and "Choose a username" in r.get_data(as_text=True)
    assert admin.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"] == 0


# ============================================================== Active Products and units in stock

def _summary(client):
    return client.get("/api/products").get_json()["data"]["summary"]


def test_active_products_and_units_follow_stock_movements(owner, staff, catalog, admin):
    s0 = _summary(owner)
    assert s0["total_products"] == 3 and s0["units_in_stock"] == 25                  # 20 + 5 + 0
    dog = catalog["products"]["DOG-001"]["product_id"]
    staff.post("/api/sales", {"product_id": dog, "quantity": 4, "unit_price": "850.00"})
    s1 = _summary(owner)
    assert s1["total_products"] == 3 and s1["units_in_stock"] == 21                  # stock-out lowers units only
    owner.post("/api/deliveries/direct", {
        "supplier_id": catalog["supplier"]["supplier_id"], "received_date": today_manila().isoformat(),
        "direct_reason": "Promo stock", "inspection_confirmed": True,
        "lines": [{"product_id": dog, "ordered_qty": 10, "accepted_qty": 10}]})
    s2 = _summary(owner)
    assert s2["total_products"] == 3 and s2["units_in_stock"] == 31                  # stock-in raises units only
    owner.post("/api/products", {"product_name": "New Cat Toy", "category": "Accessories", "unit_cost": "10",
                                 "unit_price": "20", "minimum_stock": 2, "quantity_in_stock": 6})
    s3 = _summary(owner)
    assert s3["total_products"] == 4 and s3["units_in_stock"] == 37                  # new product counts once
    owner.post(f"/api/products/{dog}/deactivate")
    s4 = _summary(owner)
    assert s4["total_products"] == 3 and s4["units_in_stock"] == 37 - 26            # inactive products excluded
    dashboard = owner.get("/api/dashboard").get_json()["data"]["stats"]
    report = owner.get("/api/reports?range=all").get_json()["data"]["kpis"]
    assert dashboard["total_products"] == s4["total_products"] and dashboard["units_in_stock"] == s4["units_in_stock"]
    assert report["units_in_stock"] == s4["units_in_stock"]                           # same definition everywhere
    assert reconciled(admin)


def test_dashboard_shows_active_products_label(owner, catalog):
    html = owner.get("/overview").get_data(as_text=True)
    assert "Active Products" in html and "25 units in stock" in html and "Total Products" not in html


# ============================================================== automatic SKUs

def _new(owner, **kw):
    body = {"product_name": kw.pop("name", "Thing"), "category": kw.pop("category", "Dog food"), "unit_cost": "10",
            "unit_price": "15", "minimum_stock": 2}
    body.update(kw)
    return owner.post("/api/products", body)


def test_sku_generated_from_category_prefix(owner, catalog, admin):
    assert owner.get("/api/products/next-sku?category=Dog%20food").get_json()["data"]["sku"] == "DOG-002"
    r = _new(owner, name="Dog Treat A")
    assert r.status_code == 201 and r.get_json()["data"]["sku"] == "DOG-002" and r.get_json()["data"]["sku_generated"]
    assert _new(owner, name="Bird thing", category="Bird supplies").get_json()["data"]["sku"] == "BRD-002"
    assert _new(owner, name="Bowl", category="Accessories").get_json()["data"]["sku"] == "ACC-001"


def test_sku_uses_highest_number_not_row_count(owner, catalog, admin):
    owner_id = catalog["products"]["DOG-001"]["created_by"]
    admin.execute("""INSERT INTO products (sku, product_name, category, unit_cost, unit_price, is_active, created_by)
                     VALUES ('DOG-014', 'Old dog item', 'Treats & toys', 1, 2, FALSE, %s)""", (owner_id,))
    assert _new(owner, name="Next dog").get_json()["data"]["sku"] == "DOG-015"         # gaps and inactive counted


def test_custom_sku_validated_and_duplicates_explained(owner, catalog):
    r = _new(owner, name="Custom", sku="dog 1!")
    assert r.status_code == 422 and "sku" in r.get_json()["fields"]
    r = _new(owner, name="Dup", sku="DOG-001")
    assert r.status_code == 422 and "already used" in r.get_json()["error"]
    r = _new(owner, name="Own code", sku="sup-xy-77")
    assert r.status_code == 201 and r.get_json()["data"]["sku"] == "SUP-XY-77"


def test_next_sku_preview_is_owner_only(staff, catalog):
    assert staff.get("/api/products/next-sku?category=Dog%20food").status_code == 403


def test_concurrent_product_creation_never_duplicates_skus(app, users, catalog, admin):
    clients = []
    for _ in range(6):
        c = ApiClient(app.test_client())
        assert c.login(OWNER_USERNAME, OWNER_PW).status_code == 302
        clients.append(c)
    results = [None] * 6

    def make(i):
        results[i] = _new(clients[i], name=f"Parallel {i}", category="Cat food").status_code
    threads = [threading.Thread(target=make, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert results == [201] * 6
    skus = [r["sku"] for r in admin.execute("SELECT sku FROM products WHERE product_name LIKE 'Parallel%'").fetchall()]
    assert len(set(skus)) == 6 and sorted(skus) == [f"CAT-{n:03d}" for n in range(2, 8)]


def test_sku_not_changed_when_category_changes(owner, catalog, admin):
    pid = catalog["products"]["DOG-001"]["product_id"]
    assert owner.patch(f"/api/products/{pid}", {"category": "Cat food"}).status_code == 200
    assert admin.execute("SELECT sku FROM products WHERE product_id = %s", (pid,)).fetchone()["sku"] == "DOG-001"


# ============================================================== sale references

def test_sale_reference_always_generated_by_server(staff, catalog, admin):
    pid = catalog["products"]["DOG-001"]["product_id"]
    r1 = staff.post("/api/sales", {"product_id": pid, "quantity": 1, "unit_price": "850", "sale_number": "SALE-9999"})
    r2 = staff.post("/api/sales", {"product_id": pid, "quantity": 1, "unit_price": "850"})
    n1, n2 = r1.get_json()["data"]["sale_number"], r2.get_json()["data"]["sale_number"]
    assert n1 == "SALE-0001" and n2 == "SALE-0002"                  # a typed reference is ignored
    assert admin.execute("SELECT COUNT(*) AS n FROM sales WHERE sale_number = 'SALE-9999'").fetchone()["n"] == 0


def test_sale_reference_skips_numbers_already_used(staff, catalog, admin, users):
    admin.execute("""INSERT INTO sales (sale_number, sold_by, total_units, total_amount, total_cost)
                     VALUES ('SALE-0001', %s, 1, 1, 1)""", (users["staff"]["user_id"],))
    pid = catalog["products"]["DOG-001"]["product_id"]
    r = staff.post("/api/sales", {"product_id": pid, "quantity": 1, "unit_price": "850"})
    assert r.get_json()["data"]["sale_number"] == "SALE-0002"


# ============================================================== purchase orders: document and dispatch

def _po(client, catalog, items=(("DOG-001", 10), ("CAT-001", 24))):
    from test_procurement import make_po
    return make_po(client, catalog, items)


def test_document_only_after_approval_and_owner_only(owner, staff, catalog, admin):
    po = _po(staff, catalog)
    no = po["po_number"]
    assert owner.get(f"/orders/{no}/document").status_code == 409                    # pending approval
    owner.post(f"/api/orders/{po['po_id']}/approve")
    assert staff.get(f"/orders/{no}/document").status_code == 403
    assert staff.get(f"/orders/{no}/document.pdf").status_code == 403
    html = owner.get(f"/orders/{no}/document").get_data(as_text=True)
    for text in (no, "Test Supplier Trading", "orders@supplier.example", "Test Dog Food 5kg", "DOG-001", "CAT-001",
                 "₱650.00", "₱6,500.00", "₱960.00", "₱7,460.00", "Test Staff", "Test Owner", "Purchase cost"):
        assert text in html, text
    assert "Sam" in html and "sam_s_pet_corner_logo_trimmed.png" in html
    row = admin.execute("SELECT status FROM purchase_orders WHERE po_id = %s", (po["po_id"],)).fetchone()
    assert row["status"] == "Approved"                                               # viewing never marks it sent


def test_document_pdf_download(owner, staff, catalog, admin):
    from services import po_document
    if not po_document.PDF_AVAILABLE:
        pytest.skip("ReportLab not installed")
    po = _po(staff, catalog)
    owner.post(f"/api/orders/{po['po_id']}/approve")
    r = owner.get(f"/orders/{po['po_number']}/document.pdf")
    assert r.status_code == 200 and r.mimetype == "application/pdf" and r.data[:5] == b"%PDF-"
    assert f'filename="{po["po_number"]}.pdf"' in r.headers["Content-Disposition"]
    assert admin.execute("SELECT status FROM purchase_orders").fetchone()["status"] == "Approved"
    assert admin.execute("SELECT COUNT(*) AS n FROM audit_log WHERE action = 'po.document'").fetchone()["n"] == 1


def test_receiving_requires_order_to_be_marked_sent(owner, staff, catalog, admin):
    from test_procurement import receive_body
    po = _po(staff, catalog)
    owner.post(f"/api/orders/{po['po_id']}/approve")
    body = receive_body(po, catalog, [("DOG-001", 10, 0, 0), ("CAT-001", 24, 0, 0)])
    r = staff.post(f"/api/orders/{po['po_id']}/receive", body)
    assert r.status_code == 409 and "marked as sent" in r.get_json()["error"]
    assert stock(admin, "DOG-001") == 20                                             # nothing stocked
    assert staff.post(f"/api/orders/{po['po_id']}/send").status_code == 403         # Staff cannot mark as sent
    r = owner.post(f"/api/orders/{po['po_id']}/send")
    assert r.status_code == 200 and r.get_json()["data"]["status"] == "Awaiting Delivery"
    row = admin.execute("SELECT sent_by, sent_at FROM purchase_orders").fetchone()
    assert row["sent_by"] == owner_id(admin) and row["sent_at"] is not None
    assert staff.post(f"/api/orders/{po['po_id']}/receive", body).status_code == 201
    assert owner.post(f"/api/orders/{po['po_id']}/send").status_code == 409         # cannot be sent twice


def owner_id(admin):
    return admin.execute("SELECT user_id FROM users WHERE role = 'Owner'").fetchone()["user_id"]


def test_deliveries_page_flags_only_sent_orders_as_receivable(owner, staff, catalog):
    po = _po(staff, catalog)
    owner.post(f"/api/orders/{po['po_id']}/approve")
    data = owner.get("/api/deliveries").get_json()["data"]
    assert [p["receivable"] for p in data["awaiting"]] == [False] and data["kpis"]["not_sent"] == 1
    owner.post(f"/api/orders/{po['po_id']}/send")
    data = owner.get("/api/deliveries").get_json()["data"]
    assert [p["receivable"] for p in data["awaiting"]] == [True] and data["kpis"]["awaiting"] == 1
    items = {i["sku"]: i["quantity_in_stock"] for i in data["awaiting"][0]["items"]}
    assert items == {"DOG-001": 20, "CAT-001": 5}                                    # current stock for the preview


def test_owner_alert_for_approved_orders_to_send(owner, staff, catalog):
    po = _po(staff, catalog)
    owner.post(f"/api/orders/{po['po_id']}/approve")
    keys = {a["key"] for a in owner.get("/api/notifications").get_json()["data"]["alerts"]}
    assert "to_send" in keys and "deliveries" not in keys
    staff_keys = {a["key"] for a in staff.get("/api/notifications").get_json()["data"]["alerts"]}
    assert "to_send" not in staff_keys


def test_supplier_shortcut_api_is_owner_only(owner, staff):
    body = {"supplier_name": "Quick Add Supplier", "phone": "0917 000 0000"}
    assert staff.post("/api/suppliers", body).status_code == 403
    r = owner.post("/api/suppliers", body)
    assert r.status_code == 201 and r.get_json()["data"]["is_active"] is True
    assert owner.post("/api/suppliers", body).status_code == 422                    # duplicate name


# ============================================================== "Other" incidents

def test_other_issue_requires_description_and_deducts_once(staff, owner, catalog, admin):
    pid = catalog["products"]["DOG-001"]["product_id"]
    base = {"product_id": pid, "issue_type": "Other", "quantity": 2, "incident_date": today_manila().isoformat()}
    r = staff.post("/api/defects", base)
    assert r.status_code == 422 and "issue_other" in r.get_json()["fields"]
    r = staff.post("/api/defects", {**base, "issue_other": "x" * 121})
    assert r.status_code == 422
    r = staff.post("/api/defects", {**base, "issue_other": "  Chewed by the shop cat  "})
    assert r.status_code == 201
    d = r.get_json()["data"]
    assert d["issue_type"] == "Other" and d["issue_other"] == "Chewed by the shop cat" and d["available_after"] == 18
    assert stock(admin, "DOG-001") == 18
    owner.post(f"/api/defects/{d['defect_id']}/write-off", {})
    assert stock(admin, "DOG-001") == 18 and reconciled(admin)                     # no second deduction
    moves = admin.execute("SELECT COUNT(*) AS n FROM stock_movements WHERE defect_id = %s", (d["defect_id"],)).fetchone()
    assert moves["n"] == 1


def test_predefined_issue_ignores_other_text(staff, catalog, admin):
    pid = catalog["products"]["DOG-001"]["product_id"]
    r = staff.post("/api/defects", {"product_id": pid, "issue_type": "Broken", "quantity": 1, "issue_other": "ignored",
                                    "incident_date": today_manila().isoformat()})
    assert r.status_code == 201 and r.get_json()["data"]["issue_other"] is None


def test_other_constraint_in_database(admin, catalog, users):
    from psycopg import errors
    pid = catalog["products"]["DOG-001"]["product_id"]
    for issue_type, other in (("Other", None), ("Other", "   "), ("Broken", "text")):
        with pytest.raises(errors.CheckViolation):
            admin.execute("""INSERT INTO defect_logs (source, product_id, issue_type, issue_other, quantity, unit_cost,
                                                      incident_date, stock_deducted, logged_by)
                             VALUES ('Existing inventory', %s, %s, %s, 1, 1, CURRENT_DATE, TRUE, %s)""",
                          (pid, issue_type, other, users["staff"]["user_id"]))


def test_other_in_reports_search_and_exports(staff, owner, catalog):
    pid = catalog["products"]["DOG-001"]["product_id"]
    d = staff.post("/api/defects", {"product_id": pid, "issue_type": "Other", "issue_other": "Water leak damage",
                                    "quantity": 1, "incident_date": today_manila().isoformat()}).get_json()["data"]
    report = owner.get("/api/reports?range=today").get_json()["data"]
    assert {"issue_type": "Other", "units": 1} in report["defects"]
    found = owner.get("/api/search?q=water%20leak").get_json()["data"]["groups"]
    assert any(g["name"] == "Defects / Incidents" for g in found)
    rows = csv_rows(owner.get(f"/defects/export.csv?ids={d['defect_id']}"))
    assert rows[0][7] == "Issue Detail" and rows[1][7] == "Water leak damage" and rows[1][6] == "Other"
    rows = csv_rows(owner.get("/reports/export.csv?report=defects&range=today"))
    header = rows[4]
    assert "issue_other" not in header and rows[5][header.index("Issue Detail")] == "Water leak damage"


# ============================================================== exports: purpose, filters, labels

def test_export_purpose_is_optional_validated_and_audited(owner, catalog, admin):
    assert owner.get("/products/export.csv").status_code == 200                     # no purpose needed
    r = owner.get("/products/export.csv?category=Dog&purpose=Monthly%20inventory%20review")
    rows = csv_rows(r)
    assert r.status_code == 200 and len(rows) == 2 and rows[1][0] == "DOG-001"     # filters respected
    assert rows[0][5:7] == ["Purchase Cost", "Selling Price"]
    details = [row["details"] for row in admin.execute(
        "SELECT details FROM audit_log WHERE action = 'products.export' ORDER BY audit_id").fetchall()]
    assert details[0]["purpose"] is None and details[1]["purpose"] == "Monthly inventory review"
    r = owner.get("/products/export.csv?purpose=" + "x" * 121)
    assert r.status_code == 422


def test_report_export_purpose_written_and_audited(owner, catalog, admin):
    r = owner.get("/reports/export.csv?report=valuation&purpose=For%20the%20accountant")
    rows = csv_rows(r)
    assert any(row and row[0] == "Purpose: For the accountant" for row in rows[:5])
    audit = admin.execute("SELECT details FROM audit_log WHERE action = 'report.export'").fetchone()["details"]
    assert audit["purpose"] == "For the accountant"
    html = owner.get("/reports/print?purpose=Board%20meeting").get_data(as_text=True)
    assert "Purpose: Board meeting" in html


def test_defect_export_with_empty_selection_is_empty(owner, staff, catalog):
    pid = catalog["products"]["DOG-001"]["product_id"]
    staff.post("/api/defects", {"product_id": pid, "issue_type": "Broken", "quantity": 1,
                                "incident_date": today_manila().isoformat()})
    rows = csv_rows(owner.get("/defects/export.csv?ids="))
    assert len(rows) == 1                                                            # header only, not everything


def test_csv_injection_still_neutralised(owner, catalog, admin):
    owner.post("/api/products", {"product_name": "=HYPERLINK(\"x\")", "category": "Accessories", "unit_cost": "1",
                                 "unit_price": "2", "minimum_stock": 1})
    rows = csv_rows(owner.get("/products/export.csv?category=Accessories"))
    assert rows[1][1].startswith("'=")


def test_staff_cannot_export_reports(staff):
    assert staff.get("/reports/export.csv?report=valuation&purpose=x").status_code == 403


# ============================================================== deployment configuration

def test_database_url_and_ssl_settings(monkeypatch):
    import importlib

    import config
    monkeypatch.setenv("DATABASE_URL", "postgresql://app%40x:p%40ss@db.example.com:6543/shop?sslmode=require")
    for name in ("DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD", "DB_SSLMODE"):
        monkeypatch.delenv(name, raising=False)
    try:
        cfg = importlib.reload(config).Config
        kwargs = config.connection_kwargs(cfg)
        assert (kwargs["host"], kwargs["port"], kwargs["dbname"], kwargs["user"], kwargs["password"], kwargs["sslmode"]) == \
            ("db.example.com", 6543, "shop", "app@x", "p@ss", "require")
    finally:
        monkeypatch.undo()
        importlib.reload(config)


def test_production_refuses_unsafe_settings():
    import app as app_module
    from config import TestConfig

    class Prod(TestConfig):
        TESTING = False
        IS_PRODUCTION = True
        SESSION_COOKIE_SECURE = False
        SECRET_KEY = "short"
    with pytest.raises(RuntimeError) as exc:
        app_module.create_app(Prod)
    assert "SECRET_KEY" in str(exc.value) and "SESSION_COOKIE_SECURE" in str(exc.value)


def test_trusted_proxy_hops_use_forwarded_client_ip(database, users):
    import app as app_module
    from config import TestConfig

    class Proxied(TestConfig):
        TRUST_PROXY_HOPS = 1
    application = app_module.create_app(Proxied)
    client = ApiClient(application.test_client())
    token = client.csrf()
    client.c.post("/login", data={"username": "nobody", "password": "x", "csrf_token": token},
                  headers={"X-Forwarded-For": "203.0.113.9", "X-Forwarded-Proto": "https"})
    import psycopg
    from conftest import admin_conn
    with admin_conn(TestConfig.DB_NAME) as conn:
        ip = conn.execute("SELECT ip_address FROM login_attempts ORDER BY attempt_id DESC LIMIT 1").fetchone()
    assert ip["ip_address"] == "203.0.113.9"
    assert psycopg is not None
