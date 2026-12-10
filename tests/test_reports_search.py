"""Dashboard, reports, exports, search and notifications use real database values."""
from conftest import OWNER_PW  # noqa: F401


def test_empty_database_pages_render(owner):
    for url in ["/overview", "/products", "/orders", "/inspection", "/defects", "/reports", "/accounts"]:
        assert owner.get(url).status_code == 200, url
    d = owner.get("/api/reports?range=all").get_json()["data"]
    assert d["kpis"]["stock_in"] == 0 and d["kpis"]["inventory_value"] in ("0", "0.00")


def test_report_figures_match_database(owner, staff, catalog, admin):
    pid = catalog["products"]["DOG-001"]["product_id"]
    staff.post("/api/sales", {"product_id": pid, "quantity": 2, "unit_price": "850"})
    d = owner.get("/api/reports?range=today").get_json()["data"]
    k = d["kpis"]
    assert k["stock_out"] == 2
    assert k["sales_revenue"] == "1700.00" and k["cost_of_goods"] == "1300.00" and k["gross_profit"] == "400.00"
    expected = admin.execute("SELECT SUM(quantity_in_stock * unit_cost)::numeric(14,2) AS v FROM products").fetchone()["v"]
    assert k["inventory_value"] == format(expected, "f")
    assert d["low_now"] == 2                                     # CAT-001 (5 < 10) and BRD-001 (0)


def test_report_csv_exports(owner, catalog, admin):
    for key in ["movements", "valuation", "low_stock", "sales", "purchase_orders", "deliveries", "defects"]:
        r = owner.get(f"/reports/export.csv?report={key}&range=all")
        assert r.status_code == 200 and r.mimetype == "text/csv", key
        assert "attachment" in r.headers["Content-Disposition"]
        assert r.headers["X-Row-Count"].isdigit()
    assert owner.get("/reports/export.csv?report=bogus").status_code in (400, 422)
    n = admin.execute("SELECT COUNT(*) AS n FROM audit_log WHERE action = 'report.export'").fetchone()["n"]
    assert n == 7


def test_print_summary(owner, catalog):
    html = owner.get("/reports/print?range=all").get_data(as_text=True)
    assert "Inventory summary" in html and "Test Supplier Trading" in html


def test_search_finds_records_and_escapes_wildcards(owner, catalog):
    d = owner.get("/api/search?q=DOG-001").get_json()["data"]
    assert "Test Dog Food 5kg" in str(d)
    d = owner.get("/api/search?q=%25").get_json()["data"]                  # a literal % matches nothing special
    assert "Test Cat Food" not in str(d)


def test_notifications_report_active_alerts(owner, catalog):
    d = owner.get("/api/notifications").get_json()["data"]
    text = str(d)
    assert "1 out of stock" in text and "2 low-stock alerts" in text
