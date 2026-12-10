"""Server-side role checks: Staff cannot reach Owner-only pages, APIs, exports or shortcuts."""
import pytest

OWNER_ONLY_GET = ["/reports", "/api/reports", "/reports/export.csv?report=movements", "/reports/print",
                  "/accounts", "/api/accounts"]
OWNER_ONLY_POST = [("/api/products", {}), ("/api/products/1/adjust", {}), ("/api/products/1/deactivate", {}),
                   ("/api/orders/1/approve", {}), ("/api/orders/1/reject", {}), ("/api/orders/1/send", {}),
                   ("/api/deliveries/direct", {}), ("/api/defects/1/resolve", {}), ("/api/defects/1/write-off", {}),
                   ("/api/suppliers", {}), ("/api/accounts", {}), ("/api/accounts/1/status", {}),
                   ("/api/accounts/1/reset-password", {})]
SHARED_PAGES = ["/overview", "/products", "/orders", "/inspection", "/defects"]


@pytest.mark.parametrize("url", OWNER_ONLY_GET)
def test_staff_blocked_from_owner_pages(staff, catalog, url):
    assert staff.get(url, headers={"Accept": "application/json"}).status_code == 403


@pytest.mark.parametrize("url,body", OWNER_ONLY_POST)
def test_staff_blocked_from_owner_actions(staff, catalog, url, body):
    assert staff.post(url, body).status_code == 403


@pytest.mark.parametrize("url", SHARED_PAGES)
def test_both_roles_see_shared_pages(owner, staff, catalog, url):
    assert owner.get(url).status_code == 200
    assert staff.get(url).status_code == 200


def test_owner_sees_owner_pages(owner, catalog):
    for url in ["/reports", "/accounts"]:
        assert owner.get(url).status_code == 200


def test_sidebar_hides_reports_for_staff(staff, owner, catalog):
    assert 'href="/reports"' not in staff.get("/overview").get_data(as_text=True)
    assert 'href="/reports"' in owner.get("/overview").get_data(as_text=True)


def test_search_shortcuts_respect_permissions(staff, owner, catalog):
    import json, re
    def shortcuts(client):
        html = client.get("/products").get_data(as_text=True)
        data = json.loads(re.search(r'<script type="application/json" id="session-data">(.*?)</script>', html, re.S).group(1))
        return json.dumps(data["shortcuts"])
    assert "/reports" not in shortcuts(staff) and "/accounts" not in shortcuts(staff)
    assert "/reports" in shortcuts(owner)


def test_notifications_hide_owner_alerts_from_staff(staff, owner, admin, catalog, users):
    admin.execute("""INSERT INTO users (full_name, username, email, password_hash, role, account_status)
                     VALUES ('Pending Person', 'pending', 'pending@pettrack.example', '!', 'Staff', 'Pending')""")
    s = str(staff.get("/api/notifications").get_json()["data"]).lower()
    o = str(owner.get("/api/notifications").get_json()["data"]).lower()
    assert "account request" not in s
    assert "staff account request" in o


def test_htmx_fragment_and_full_page(owner, catalog):
    full = owner.get("/products").get_data(as_text=True)
    frag = owner.get("/products", headers={"HX-Request": "true", "HX-Target": "page-root"})
    body = frag.get_data(as_text=True)
    assert "<html" in full and "<html" not in body
    assert 'data-page="products"' in body
    assert frag.headers.get("HX-Push-Url") == "/products"
    assert "HX-Request" in frag.headers.get("Vary", "")
    restore = owner.get("/products", headers={"HX-Request": "true", "HX-History-Restore-Request": "true"})
    assert "<html" in restore.get_data(as_text=True)


def test_security_headers(owner):
    r = owner.get("/overview")
    assert "script-src 'self'" in r.headers["Content-Security-Policy"]
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["Cache-Control"] == "no-store"


def test_csrf_required_for_api_writes(owner, catalog):
    r = owner.c.post("/api/sales", json={"product_id": 1, "quantity": 1, "unit_price": "850"},
                     headers={"Accept": "application/json"})
    assert r.status_code == 400
