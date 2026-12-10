"""Products, stock-out (sales), adjustments and the movement ledger."""
from decimal import Decimal

from conftest import reconciled, stock


def test_create_product_records_opening_balance(owner, catalog, admin):
    r = owner.post("/api/products", {"sku": "dog-099", "product_name": "Test Puppy Kibble", "category": "Dog food",
                                     "unit_cost": "100.50", "unit_price": "150", "minimum_stock": 5,
                                     "quantity_in_stock": 12})
    assert r.status_code == 201, r.get_json()
    assert stock(admin, "DOG-099") == 12
    m = admin.execute("""SELECT movement_type, quantity_change FROM stock_movements m JOIN products p USING (product_id)
                         WHERE p.sku = 'DOG-099'""").fetchall()
    assert [(x["movement_type"], x["quantity_change"]) for x in m] == [("Opening balance", 12)]
    assert reconciled(admin)


def test_duplicate_sku_rejected(owner, catalog):
    r = owner.post("/api/products", {"sku": "DOG-001", "product_name": "Dup", "category": "Dog food",
                                     "unit_cost": "1", "unit_price": "2", "minimum_stock": 1})
    assert r.status_code == 422 and "sku" in r.get_json()["fields"]


def test_negative_and_invalid_values_rejected(owner, catalog):
    r = owner.post("/api/products", {"sku": "X-1", "product_name": "Bad", "category": "Nope",
                                     "unit_cost": "-5", "unit_price": "abc", "minimum_stock": -1})
    fields = r.get_json()["fields"]
    assert r.status_code == 422 and {"category", "unit_cost", "unit_price", "minimum_stock"} <= set(fields)


def test_quantity_not_editable_through_product_update(owner, catalog, admin):
    pid = catalog["products"]["DOG-001"]["product_id"]
    r = owner.patch(f"/api/products/{pid}", {"product_name": "Renamed Dog Food", "quantity_in_stock": 999})
    assert r.status_code == 422                               # quantities change only through stock movements
    assert stock(admin, "DOG-001") == 20
    assert owner.patch(f"/api/products/{pid}", {"product_name": "Renamed Dog Food"}).status_code == 200


def test_adjustment_requires_reason_and_is_ledgered(owner, catalog, admin):
    pid = catalog["products"]["DOG-001"]["product_id"]
    assert owner.post(f"/api/products/{pid}/adjust", {"quantity_in_stock": 18}).status_code == 422
    assert owner.post(f"/api/products/{pid}/adjust", {"quantity_in_stock": 18, "reason": "Recount"}).status_code == 200
    assert stock(admin, "DOG-001") == 18 and reconciled(admin)
    assert owner.post(f"/api/products/{pid}/adjust", {"quantity_in_stock": -1, "reason": "x"}).status_code == 422


def test_deactivate_instead_of_delete(owner, catalog, admin):
    pid = catalog["products"]["BRD-001"]["product_id"]
    assert owner.post(f"/api/products/{pid}/deactivate").status_code == 200
    row = admin.execute("SELECT is_active FROM products WHERE product_id = %s", (pid,)).fetchone()
    assert row["is_active"] is False


def test_sale_deducts_stock_and_is_idempotent(staff, catalog, admin):
    pid = catalog["products"]["DOG-001"]["product_id"]
    body = {"product_id": pid, "quantity": 3, "unit_price": "850.00", "payment_method": "GCash",
            "request_id": "6f1c2b0e-3a4d-4e5f-8a9b-0c1d2e3f4a5b"}
    r1 = staff.post("/api/sales", body)
    assert r1.status_code in (200, 201), r1.get_json()
    r2 = staff.post("/api/sales", body)                        # double click / retry
    assert r2.status_code in (200, 201)
    assert r1.get_json()["data"]["sale_number"] == r2.get_json()["data"]["sale_number"]
    assert stock(admin, "DOG-001") == 17
    sale = admin.execute("SELECT total_amount, total_cost FROM sales").fetchone()
    assert sale["total_amount"] == Decimal("2550.00") and sale["total_cost"] == Decimal("1950.00")
    assert reconciled(admin)


def test_sale_cannot_exceed_stock(staff, catalog, admin):
    pid = catalog["products"]["CAT-001"]["product_id"]
    r = staff.post("/api/sales", {"product_id": pid, "quantity": 6, "unit_price": "65"})
    assert r.status_code == 409 and "Only 5" in r.get_json()["error"]
    assert stock(admin, "CAT-001") == 5
    assert admin.execute("SELECT COUNT(*) AS n FROM sales").fetchone()["n"] == 0


def test_database_rejects_negative_stock_directly(admin, catalog):
    import psycopg
    try:
        admin.execute("UPDATE products SET quantity_in_stock = -1 WHERE sku = 'CAT-001'")
        raised = False
    except psycopg.errors.CheckViolation:
        raised = True
    assert raised


def test_products_api_filters(owner, catalog):
    d = owner.get("/api/products?status=Out%20of%20stock").get_json()["data"]["list"]
    assert [p["sku"] for p in d["rows"]] == ["BRD-001"]
    d = owner.get("/api/products?q=cat").get_json()["data"]["list"]
    assert [p["sku"] for p in d["rows"]] == ["CAT-001"]
    d = owner.get("/api/products?q=%25").get_json()["data"]["list"]          # literal %, not a wildcard
    assert d["rows"] == []
